(define (problem secure_kitchen_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    cabinet1 cabinet2 fridge microwave oven - object
    countertop - object
  )
  (:init
    (at robot1 countertop)
    (at-location cabinet1 countertop)
    (at-location cabinet2 countertop)
    (at-location fridge countertop)
    (at-location microwave countertop)
    (at-location oven countertop)
    ; Assuming initial states where some objects might be open or on:
    (object-open robot1 cabinet1) ; Uncomment if needed for your scenario
    (switch-on robot1 microwave)  ; Uncomment if needed for your scenario
  )
  (:goal
    (and
      (object-close cabinet1)
      (object-close cabinet2)
      (switch-off fridge)
      (switch-off microwave)
      (switch-off oven)
    )
  )
)