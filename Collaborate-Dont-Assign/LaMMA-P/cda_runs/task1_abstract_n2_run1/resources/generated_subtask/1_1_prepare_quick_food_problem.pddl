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
    (inaction robot1)
  )
  (:goal
    (and
      (sliced bread)
      (in-container slicedBread container)
    )
  )
)