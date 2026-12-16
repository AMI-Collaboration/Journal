(define (problem prepare_quick_food_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    bread - object
    container - object
    counterTop - object
  )
  (:init
    (at robot1 counterTop)
    (at-location bread counterTop)
  )
  (:goal
    (and
      (sliced bread)
      (at-location bread container) ; Assuming you want bread to be placed at container after slicing.
    )
  )
)