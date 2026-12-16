(define (problem prepare_warm_drink_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    kettle - object
    sink - object
    tap - object
    stove - object
    kitchenCounter - object
  )
  (:init
    (at robot2 kitchenCounter)
    (at-location kettle kitchenCounter)
    (at-location stove kitchenCounter) ; Assuming stove is also at kitchenCounter for simplicity.
    (at-location tap sink)
  )
  (:goal
    (and
      (switch-on robot2 stove)
      ; Assuming you want something like "kettle is on stove and switched on" as part of goal, adjust accordingly.
      (at-location kettle stove) 
      ; You might want additional goals based on your specific requirements.
    )
  )
)